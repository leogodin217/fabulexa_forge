# ride-sharing-marketplace / base

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| drivers | 2162 | 28 | 2162 |
| engine__decision | 0 | 13 | 0 |
| matches | 6233 | 13 | 6233 |
| riders | 2369 | 32 | 2369 |
| zones | 3 | 15 | 3 |

## Signatures

- engine__decision: 0 rows
- riders.deactivated_at: 100 % NULL
- zones.deactivated_at: 100 % NULL
- zones.origin_number: 100 % NULL

## Columns over 30 % NULL

### riders

- deactivated_at (TIMESTAMP): 100.0 %

### zones

- deactivated_at (TIMESTAMP): 100.0 %
- origin_number (BIGINT): 100.0 %
