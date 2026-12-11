# ride-sharing

## Identity

- base format 19
- runtime start: 2026-01-05T00:00:00+00:00
- branch `trunk`: parent null, forked_at null, slice_at 604800000000000

## Tables

| table | category | rows |
|---|---|---:|
| `history` | fixed | 14675 |
| `records__driver` | records | 6 |
| `records__engine__decision` | records | 1454 |
| `records__engine__pairing` | records | 0 |
| `records__engine__queue` | records | 1 |
| `records__rider` | records | 12 |
| `records__trip` | records | 1454 |
| `records__zone` | records | 5 |
| `membership__driver__capacity__holders` | membership | 1454 |
| `membership__engine__decision__bindings` | membership | 1454 |
| `membership__engine__queue__waiters` | membership | 914 |
| `membership__trip__roles__bound` | membership | 2908 |
| `membership__trip__roles__output` | membership | 0 |

Empty tables: `records__engine__pairing`, `membership__trip__roles__output`

## Types

### `driver`

- tracked columns: `prop__capacity__allocated`, `prop__capacity__queue`
- capacity: units
- gated: no
- shared_by: `region`
- origins:
  - `listed`: listed

### `rider`

- tracked columns: none
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `listed`: listed

### `trip`

- tracked columns: `prop__state__trip`, `prop__run__trip`, `prop__status`
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `rate_per:trip_requests`: rate_per, link `prop__rider`

### `zone`

- tracked columns: none
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `listed`: listed

## Membership tables

| table | rows |
|---|---:|
| `membership__driver__capacity__holders` | 1454 |
| `membership__engine__decision__bindings` | 1454 |
| `membership__engine__queue__waiters` | 914 |
| `membership__trip__roles__bound` | 2908 |
| `membership__trip__roles__output` | 0 |
