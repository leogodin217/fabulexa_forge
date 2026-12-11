# retail

## Identity

- base format 19
- runtime start: 2022-03-01T00:00:00+00:00
- branch `trunk`: parent null, forked_at null, slice_at 89596800000000000

## Tables

| table | category | rows |
|---|---|---:|
| `history` | fixed | 708278 |
| `records__customer` | records | 11447 |
| `records__engine__decision` | records | 123565 |
| `records__engine__pairing` | records | 0 |
| `records__infrastructure` | records | 1 |
| `records__product` | records | 199 |
| `membership__customer__roles__bound` | membership | 90408 |
| `membership__customer__roles__output` | membership | 0 |
| `membership__engine__decision__bindings` | membership | 93721 |
| `membership__infrastructure__roles__bound` | membership | 0 |
| `membership__infrastructure__roles__output` | membership | 0 |

Empty tables: `records__engine__pairing`, `membership__customer__roles__output`, `membership__infrastructure__roles__bound`, `membership__infrastructure__roles__output`

## Types

### `customer`

- tracked columns: `prop__state__shopping_session`, `prop__run__shopping_session`, `prop__total_purchases`
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `arrives:customer_arrivals`: arrives

### `infrastructure`

- tracked columns: `prop__state__storefront_health`, `prop__run__storefront_health`, `prop__status`, `prop__error_rate`
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `listed`: listed

### `product`

- tracked columns: none
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `listed`: listed
  - `generated`: generated
  - `arrives:product_minting`: arrives

## Membership tables

| table | rows |
|---|---:|
| `membership__customer__roles__bound` | 90408 |
| `membership__customer__roles__output` | 0 |
| `membership__engine__decision__bindings` | 93721 |
| `membership__infrastructure__roles__bound` | 0 |
| `membership__infrastructure__roles__output` | 0 |
