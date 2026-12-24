## overview

These are the systems Cascade Coffee Supply runs on, as a copy of their database.
Cascade sells coffee equipment, parts and cups to about 600 cafés, roasters,
bakeries, hotels and offices in Oregon and southwest Washington, repairs the
machines, answers its customers' problems and bills them on account. The copy
holds fifteen months, from 2025-10-01 to the end of 2026. The business, its
people and its customers are invented; the cities are real.

A table here is what an application keeps: each customer, order, bill, case or
job once, as it stands now, under its `id`. A column ending in `_id` holds the
`id` of a row in another table. How things came to stand as they do is in one
more table, `versions`: one row for every change of most things that change, with
the old value and the new.

It is the raw material of a warehouse. Start with one customer: take an `id` from
`accounts`, read its `orders`, their `order_lines` and the `invoices`, and see
what is still owed. Then take one order and read its rows in `versions`. That is where
its history is, and turning it into a table a person can read is the first
real job of a warehouse.

### Reading the log

`versions.item_type` says what changed, `versions.item_id` which one, and `versions.changes`
holds each changed column with its old and its new value, as text. One order
that was held for credit, and when the hold ended:

```sql
-- on the source.yaml export
SELECT strftime(occurred_at, '%Y-%m-%d %H:%M') AS occurred,
       json_extract_string(changes, '$.status[1]') AS status,
       json_extract_string(changes, '$.hold_reason[0]') AS reason_before,
       json_extract_string(changes, '$.hold_reason[1]') AS reason_after
FROM versions
WHERE item_type = 'order' AND item_id = 'SO-219403'
  AND json_exists(changes, '$.hold_reason')
ORDER BY id;
```

Result:

| occurred | status | reason_before | reason_after |
|---|---|---|---|
| 2025-11-04 13:51 | on_credit_hold | NULL | overdue |
| 2025-11-07 12:28 | picking | overdue | NULL |

### Things to know before you build on it

- **A value can be emptied.** A hold that is over leaves `orders.hold_reason` empty
  again, and a customer whose representative has left has an empty
  `accounts.sales_rep_id` until a colleague takes over. In the log that is an update from
  a value to null. It is news like any other: a load that skips nulls, or keeps
  "the last value that was not null", gives such customers a representative who is gone.
- **`orders.sales_rep_id` is who looked after the customer when the order was placed**,
  and empty when nobody did. It does not follow the customer to the next representative.
- **An order's amount can grow after its first row in the log.** A customer whose goods come to
  less than the minimum for free delivery may add something, and then `orders.amount_cents`
  and `orders.line_count` rise and `orders.delivery_charge_cents` settles, all in the first hour and before anything
  is picked. The last amount is the order's; the ones before it were never billed. One of them:

  ```sql
  -- on the source.yaml export
  SELECT strftime(occurred_at, '%H:%M') AS occurred, event,
         json_extract_string(changes, '$.line_count[1]') AS lines,
         json_extract_string(changes, '$.amount_cents[0]') AS cents_before,
         json_extract_string(changes, '$.amount_cents[1]') AS cents_after
  FROM versions
  WHERE item_type = 'order' AND item_id = 'SO-218355'
    AND json_exists(changes, '$.amount_cents')
  ORDER BY id;
  ```

  Result:

  | occurred | event | lines | cents_before | cents_after |
  |---|---|---|---|---|
  | 08:37 | create | 3 | NULL | 8950 |
  | 08:45 | update | 4 | 8950 | 11050 |
  | 08:53 | update | 5 | 11050 | 14650 |
  | 09:01 | update | 6 | 14650 | 21050 |
- **A quote still being written** has 2025-10-01 00:00 in `valid_until`, a place
  held open: every quote's `create` row in `versions` carries it, and the real date
  comes with the update that sends the quote. No quote in `quotes` is still being
  written at the end of the data.
- **An update that says nothing about a column** leaves the column out of
  `versions.changes`. To know a column on a given day, take the last row up to then that names it.
- **Some tables never change** once a row is written (`invoice_lines`, `statements`,
  `credit_notes`, `visits`, `payslips` and the like). They are not in `versions`; their own
  dates say when they came. Nor are `absences`, `overtime`, `conversations`,
  `conversation_members`, `places`, `rosters`, `roster_places` and `shifts`, which do
  change: `updated_at` says when a row last did.
- **Amounts are whole cents**, in columns ending in `_cents`. Lengths of time end in
  `_ns` and are nanoseconds: a day is 86,400,000,000,000. Times are Portland's
  own, and the clock changes on 2025-11-02, 2026-03-08 and 2026-11-01.
- **`shifts` holds the finance calendar too**: the paydays, the sending of reminders and the month
  ends are rows of it, under the `shift_patterns` that have no `shift_type`.
- **`old_site_cards`** is what was copied from the system before this one, on
  2025-10-01. Everything that names a card was there before that day.

The live feed, `cascade.order` and the rest, has these tables' names, columns and ids, but
not `updated_at`: an event's `ts` says when. `ts` is the last change the topic carries, and
can be earlier than the table's `updated_at`, which also counts a change of a column the
topic leaves out.
