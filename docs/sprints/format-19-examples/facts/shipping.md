# shipping

## Identity

- base format 19
- runtime start: 2026-01-05T00:00:00+00:00
- branch `trunk`: parent null, forked_at null, slice_at 7862400000000000

## Tables

| table | category | rows |
|---|---|---:|
| `history` | fixed | 96723 |
| `records__customer` | records | 411 |
| `records__delivery_slot` | records | 2 |
| `records__employment` | records | 93 |
| `records__engine__booking` | records | 4286 |
| `records__engine__decision` | records | 2514 |
| `records__engine__pairing` | records | 0 |
| `records__engine__queue` | records | 6 |
| `records__engine__waiter` | records | 0 |
| `records__order` | records | 2514 |
| `records__purchase_order` | records | 231 |
| `records__shift_diary` | records | 2 |
| `records__stock` | records | 24 |
| `membership__customer__roles__bound` | membership | 0 |
| `membership__customer__roles__output` | membership | 0 |
| `membership__delivery_slot__booking__free_list` | membership | 0 |
| `membership__delivery_slot__booking__supply_modulations` | membership | 0 |
| `membership__employment__roles__bound` | membership | 1789 |
| `membership__employment__roles__output` | membership | 0 |
| `membership__employment__capacity__holders` | membership | 4982 |
| `membership__engine__decision__bindings` | membership | 2514 |
| `membership__engine__queue__waiters` | membership | 2833 |
| `membership__engine__waiter__priority_map` | membership | 0 |
| `membership__order__roles__bound` | membership | 5187 |
| `membership__order__roles__output` | membership | 0 |
| `membership__purchase_order__roles__bound` | membership | 231 |
| `membership__purchase_order__roles__output` | membership | 0 |
| `membership__shift_diary__booking__free_list` | membership | 0 |
| `membership__shift_diary__booking__supply_modulations` | membership | 1 |

Empty tables: `records__engine__pairing`, `records__engine__waiter`, `membership__customer__roles__bound`, `membership__customer__roles__output`, `membership__delivery_slot__booking__free_list`, `membership__delivery_slot__booking__supply_modulations`, `membership__employment__roles__output`, `membership__engine__waiter__priority_map`, `membership__order__roles__output`, `membership__purchase_order__roles__output`, `membership__shift_diary__booking__free_list`

## Types

### `customer`

- tracked columns: `prop__state__genesis_customer`, `prop__run__genesis_customer`, `prop__state__customer_lifecycle`, `prop__run__customer_lifecycle`, `prop__stage`, `prop__satisfaction`, `prop__engagement`
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `generated`: generated
  - `arrives:acquisition_stream`: arrives

### `delivery_slot`

- tracked columns: `prop__booking__next_opening`
- capacity: booking
- gated: no
- shared_by: none
- origins:
  - `listed`: listed

### `employment`

- tracked columns: `prop__state__genesis_employment`, `prop__run__genesis_employment`, `prop__state__employment`, `prop__run__employment`, `prop__state__shift_cycle`, `prop__run__shift_cycle`, `prop__capacity__allocated`, `prop__capacity__open`, `prop__capacity__queue`, `prop__stage`, `prop__burnout`
- capacity: units
- gated: yes
- shared_by: `skill`, `facility`
- origins:
  - `generated`: generated
  - `arrives:hiring_stream`: arrives

### `order`

- tracked columns: `prop__state__fulfillment`, `prop__run__fulfillment`, `prop__state__support_case`, `prop__run__support_case`, `prop__stage`, `prop__distress`
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `rate_per:order_stream`: rate_per, link `prop__customer_ref`

### `purchase_order`

- tracked columns: `prop__state__replenishment`, `prop__run__replenishment`, `prop__stage`
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `rate_per:po_baseline`: rate_per, link `prop__stock_line`
  - `rate_per:po_stream`: rate_per, link `prop__stock_line`

### `shift_diary`

- tracked columns: `prop__booking__next_opening`
- capacity: booking
- gated: no
- shared_by: none
- origins:
  - `listed`: listed

### `stock`

- tracked columns: `prop__on_hand`, `prop__backorders`
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `generated`: generated

## Membership tables

| table | rows |
|---|---:|
| `membership__customer__roles__bound` | 0 |
| `membership__customer__roles__output` | 0 |
| `membership__delivery_slot__booking__free_list` | 0 |
| `membership__delivery_slot__booking__supply_modulations` | 0 |
| `membership__employment__roles__bound` | 1789 |
| `membership__employment__roles__output` | 0 |
| `membership__employment__capacity__holders` | 4982 |
| `membership__engine__decision__bindings` | 2514 |
| `membership__engine__queue__waiters` | 2833 |
| `membership__engine__waiter__priority_map` | 0 |
| `membership__order__roles__bound` | 5187 |
| `membership__order__roles__output` | 0 |
| `membership__purchase_order__roles__bound` | 231 |
| `membership__purchase_order__roles__output` | 0 |
| `membership__shift_diary__booking__free_list` | 0 |
| `membership__shift_diary__booking__supply_modulations` | 1 |
