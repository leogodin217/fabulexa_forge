# ride-sharing / base

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| dispatch_queues | 1 | 10 | 1 |
| drivers | 6 | 13 | 6 |
| engine__pairing | 0 | 13 | 0 |
| pickup_assignments | 1454 | 13 | 1454 |
| riders | 12 | 9 | 12 |
| trips | 1454 | 12 | 1454 |
| zones | 5 | 9 | 5 |

## Signatures

- dispatch_queues.deactivated_at: 100 % NULL
- dispatch_queues.origin_number: 100 % NULL
- drivers.deactivated_at: 100 % NULL
- drivers.origin_number: 100 % NULL
- engine__pairing: 0 rows
- pickup_assignments.deactivated_at: 100 % NULL
- riders.deactivated_at: 100 % NULL
- riders.origin_number: 100 % NULL
- zones.deactivated_at: 100 % NULL
- zones.origin_number: 100 % NULL

## Columns over 30 % NULL

### dispatch_queues

- deactivated_at (TIMESTAMP): 100.0 %
- origin_number (BIGINT): 100.0 %

### drivers

- deactivated_at (TIMESTAMP): 100.0 %
- origin_number (BIGINT): 100.0 %

### pickup_assignments

- deactivated_at (TIMESTAMP): 100.0 %

### riders

- deactivated_at (TIMESTAMP): 100.0 %
- origin_number (BIGINT): 100.0 %

### zones

- deactivated_at (TIMESTAMP): 100.0 %
- origin_number (BIGINT): 100.0 %
