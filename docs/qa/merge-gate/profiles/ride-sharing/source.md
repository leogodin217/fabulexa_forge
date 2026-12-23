# ride-sharing / source

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| dispatch_queue_waits | 1028 | 5 | 1 |
| dispatch_queues | 1 | 5 | 1 |
| driver_assignments | 1531 | 5 | 6 |
| drivers | 6 | 7 | 6 |
| riders | 10000 | 3 | 10000 |
| trip_parties | 3062 | 7 | 1531 |
| trips | 1531 | 6 | 1531 |
| versions | 9474 | 6 | 9474 |
| zones | 5 | 3 | 5 |

## Signatures

- dispatch_queue_waits: 1028 rows over 1 distinct dispatch_queue_id
- driver_assignments: 1531 rows over 6 distinct driver_id
- trip_parties.released_at: 50.1 % NULL
- trip_parties: 3062 rows over 1531 distinct trip_id

## Columns over 30 % NULL

### trip_parties

- released_at (TIMESTAMP): 50.1 %
