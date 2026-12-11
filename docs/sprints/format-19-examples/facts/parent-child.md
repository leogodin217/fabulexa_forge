# parent-child

## Identity

- base format 19
- runtime start: 2026-01-05T00:00:00+00:00
- branch `trunk`: parent null, forked_at null, slice_at 5000000000000

## Tables

| table | category | rows |
|---|---|---:|
| `history` | fixed | 186 |
| `records__engine__decision` | records | 0 |
| `records__engine__pairing` | records | 0 |
| `records__group` | records | 12 |
| `records__member` | records | 27 |
| `membership__engine__decision__bindings` | membership | 0 |
| `membership__member__roles__bound` | membership | 0 |
| `membership__member__roles__output` | membership | 0 |

Empty tables: `records__engine__decision`, `records__engine__pairing`, `membership__engine__decision__bindings`, `membership__member__roles__bound`, `membership__member__roles__output`

## Types

### `group`

- tracked columns: none
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `generated`: generated
  - `arrives:group_arrivals`: arrives

### `member`

- tracked columns: `prop__state__membered`, `prop__run__membered`
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `arrives:member_arrivals`: arrives
  - `arrives:solo_arrivals`: arrives

## Membership tables

| table | rows |
|---|---:|
| `membership__engine__decision__bindings` | 0 |
| `membership__member__roles__bound` | 0 |
| `membership__member__roles__output` | 0 |
