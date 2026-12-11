# saas

## Identity

- base format 19
- runtime start: 2026-01-01T00:00:00+00:00
- branch `trunk`: parent null, forked_at null, slice_at 157680000000000000

## Tables

| table | category | rows |
|---|---|---:|
| `history` | fixed | 989719 |
| `records__company` | records | 533 |
| `records__engine__decision` | records | 423585 |
| `records__engine__pairing` | records | 0 |
| `records__sku` | records | 3 |
| `records__user` | records | 10167 |
| `membership__company__roles__bound` | membership | 0 |
| `membership__company__roles__output` | membership | 0 |
| `membership__engine__decision__bindings` | membership | 423585 |
| `membership__user__roles__bound` | membership | 238965 |
| `membership__user__roles__output` | membership | 0 |

Empty tables: `records__engine__pairing`, `membership__company__roles__bound`, `membership__company__roles__output`, `membership__user__roles__output`

## Types

### `company`

- tracked columns: `prop__state__company_lifecycle`, `prop__run__company_lifecycle`, `prop__status`, `prop__seat_price`, `prop__pct_of_list_rate`, `prop__engagement_score`
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `arrives:company_arrivals`: arrives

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
| `membership__company__roles__bound` | 0 |
| `membership__company__roles__output` | 0 |
| `membership__engine__decision__bindings` | 423585 |
| `membership__user__roles__bound` | 238965 |
| `membership__user__roles__output` | 0 |
