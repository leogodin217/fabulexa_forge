# saas-billing

## Identity

- base format 19
- runtime start: 2026-01-01T00:00:00+00:00
- branch `trunk`: parent null, forked_at null, slice_at 157680000000000000

## Tables

| table | category | rows |
|---|---|---:|
| `history` | fixed | 1025594 |
| `records__company` | records | 533 |
| `records__credit` | records | 370 |
| `records__engine__decision` | records | 425794 |
| `records__engine__pairing` | records | 0 |
| `records__plan_terms` | records | 3 |
| `records__promotion` | records | 5 |
| `records__rate_tier` | records | 10 |
| `records__sku` | records | 7 |
| `records__user` | records | 10132 |
| `membership__company__roles__bound` | membership | 370 |
| `membership__company__roles__output` | membership | 0 |
| `membership__engine__decision__bindings` | membership | 425794 |
| `membership__user__roles__bound` | membership | 288885 |
| `membership__user__roles__output` | membership | 0 |

Empty tables: `records__engine__pairing`, `membership__company__roles__output`, `membership__user__roles__output`

## Types

### `company`

- tracked columns: `prop__state__company_lifecycle`, `prop__run__company_lifecycle`, `prop__status`, `prop__seat_price`, `prop__pct_of_list_rate`, `prop__term_commit`, `prop__allowance_override`, `prop__engagement_score`
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `arrives:company_arrivals`: arrives

### `credit`

- tracked columns: none
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `made_by:company.mint_credit`: made_by, link `prop__company`

### `plan_terms`

- tracked columns: none
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `listed`: listed

### `promotion`

- tracked columns: none
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `listed`: listed

### `rate_tier`

- tracked columns: none
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `listed`: listed

### `sku`

- tracked columns: none
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `listed`: listed

### `user`

- tracked columns: `prop__state__user_lifecycle`, `prop__run__user_lifecycle`, `prop__status`
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `rate_per:user_arrivals`: rate_per, link `prop__company`

## Membership tables

| table | rows |
|---|---:|
| `membership__company__roles__bound` | 370 |
| `membership__company__roles__output` | 0 |
| `membership__engine__decision__bindings` | 425794 |
| `membership__user__roles__bound` | 288885 |
| `membership__user__roles__output` | 0 |
