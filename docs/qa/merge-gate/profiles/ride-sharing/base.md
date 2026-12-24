# ride-sharing / base

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| dispatch_queues | 1 | 8 | 1 |
| drivers | 6 | 11 | 6 |
| engine__pairing | 0 | 11 | 0 |
| pickup_assignments | 1531 | 11 | 1531 |
| riders | 10000 | 7 | 10000 |
| trips | 1531 | 10 | 1531 |
| zones | 5 | 7 | 5 |

## Signatures

- dispatch_queues.deactivated_at: 100 % NULL
- drivers.deactivated_at: 100 % NULL
- engine__pairing: 0 rows
- pickup_assignments.deactivated_at: 100 % NULL
- riders.deactivated_at: 100 % NULL
- zones.deactivated_at: 100 % NULL

## Columns over 30 % NULL

### dispatch_queues

- deactivated_at (TIMESTAMP): 100.0 %

### drivers

- deactivated_at (TIMESTAMP): 100.0 %

### pickup_assignments

- deactivated_at (TIMESTAMP): 100.0 %

### riders

- deactivated_at (TIMESTAMP): 100.0 %

### zones

- deactivated_at (TIMESTAMP): 100.0 %
