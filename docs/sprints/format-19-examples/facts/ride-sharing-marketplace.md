# ride-sharing-marketplace

## Identity

- base format 19
- runtime start: 2026-01-09T00:00:00+00:00
- branch `trunk`: parent null, forked_at null, slice_at 2592000000000000

## Tables

| table | category | rows |
|---|---|---:|
| `history` | fixed | 187181 |
| `records__driver` | records | 2073 |
| `records__engine__decision` | records | 0 |
| `records__engine__pairing` | records | 6520 |
| `records__rider` | records | 2421 |
| `records__zone_market` | records | 3 |
| `membership__driver__roles__bound` | membership | 0 |
| `membership__driver__roles__output` | membership | 0 |
| `membership__engine__decision__bindings` | membership | 0 |
| `membership__rider__roles__bound` | membership | 0 |
| `membership__rider__roles__output` | membership | 0 |

Empty tables: `records__engine__decision`, `membership__driver__roles__bound`, `membership__driver__roles__output`, `membership__engine__decision__bindings`, `membership__rider__roles__bound`, `membership__rider__roles__output`

## Types

### `driver`

- tracked columns: `prop__state__driver_journey`, `prop__run__driver_journey`, `prop__status`, `prop__zone`, `prop__session_rides`
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `rate_per:driver_acquisition`: rate_per, link `prop__base_zone`

### `rider`

- tracked columns: `prop__state__rider_journey`, `prop__run__rider_journey`, `prop__status`, `prop__ride_count`, `prop__loyalty_band`
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `rate_per:rider_acquisition`: rate_per, link `prop__zone`

### `zone_market`

- tracked columns: `prop__rider_pull`, `prop__driver_pull`, `prop__demand_pressure`, `prop__supply_pressure`
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `listed`: listed

## Membership tables

| table | rows |
|---|---:|
| `membership__driver__roles__bound` | 0 |
| `membership__driver__roles__output` | 0 |
| `membership__engine__decision__bindings` | 0 |
| `membership__rider__roles__bound` | 0 |
| `membership__rider__roles__output` | 0 |
