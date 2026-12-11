# ride-sharing-marketplace / base

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| drivers | 2073 | 28 | 2073 |
| engine__decision | 0 | 13 | 0 |
| matches | 6520 | 13 | 6520 |
| riders | 2421 | 32 | 2421 |
| zones | 3 | 19 | 3 |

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
