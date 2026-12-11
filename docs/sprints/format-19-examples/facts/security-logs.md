# security-logs

## Identity

- base format 19
- runtime start: 2026-01-05T08:00:00+00:00
- branch `trunk`: parent null, forked_at null, slice_at 7776000000000000

## Tables

| table | category | rows |
|---|---|---:|
| `history` | fixed | 903617 |
| `records__account` | records | 117 |
| `records__engine__decision` | records | 438499 |
| `records__engine__pairing` | records | 0 |
| `records__fw_rule` | records | 9 |
| `records__host` | records | 121 |
| `records__server` | records | 42 |
| `membership__engine__decision__bindings` | membership | 325939 |
| `membership__host__roles__bound` | membership | 325792 |
| `membership__host__roles__output` | membership | 0 |

Empty tables: `records__engine__pairing`, `membership__host__roles__output`

## Types

### `account`

- tracked columns: none
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `generated`: generated
  - `listed`: listed

### `fw_rule`

- tracked columns: none
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `listed`: listed

### `host`

- tracked columns: `prop__state__dispatch`, `prop__run__dispatch`, `prop__state__session_developer`, `prop__run__session_developer`, `prop__state__session_finance`, `prop__run__session_finance`, `prop__state__session_kiosk`, `prop__run__session_kiosk`, `prop__state__weekend_developer`, `prop__run__weekend_developer`, `prop__state__weekend_finance`, `prop__run__weekend_finance`, `prop__state__weekend_kiosk`, `prop__run__weekend_kiosk`, `prop__state__session_service_account`, `prop__run__session_service_account`, `prop__state__approach_anytime`, `prop__run__approach_anytime`, `prop__state__approach_burst`, `prop__run__approach_burst`, `prop__state__approach_business_hours`, `prop__run__approach_business_hours`, `prop__breadth`, `prop__failed_attempts`, `prop__pending_dst_zone`, `prop__pending_dst_port`
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `generated`: generated
  - `listed`: listed

### `server`

- tracked columns: `prop__port`
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `listed`: listed

## Membership tables

| table | rows |
|---|---:|
| `membership__engine__decision__bindings` | 325939 |
| `membership__host__roles__bound` | 325792 |
| `membership__host__roles__output` | 0 |
