# ride-sharing-marketplace / base

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| drivers | 2040 | 26 | 2040 |
| engine__decision | 0 | 11 | 0 |
| matches | 6374 | 11 | 6374 |
| riders | 2454 | 30 | 2454 |
| zones | 3 | 17 | 3 |

## Signatures

- engine__decision: 0 rows
- riders.deactivated_at: 100 % NULL
- zones.deactivated_at: 100 % NULL

## Columns over 30 % NULL

### riders

- deactivated_at (TIMESTAMP): 100.0 %

### zones

- deactivated_at (TIMESTAMP): 100.0 %
