# ride-sharing / corrupted-source

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| dispatch_queue_waits | 840 | 5 | 1 |
| dispatch_queues | 1 | 5 | 1 |
| driver_assignments | 1407 | 5 | 6 |
| drivers | 6 | 7 | 6 |
| riders | 12 | 3 | 12 |
| trip_parties | 4221 | 7 | 1407 |
| trips | 1407 | 5 | 1407 |
| versions | 8742 | 6 | 8742 |
| zones | 5 | 3 | 5 |

## Signatures

- dispatch_queue_waits: 840 rows over 1 distinct dispatch_queue_id
- driver_assignments: 1407 rows over 6 distinct driver_id
- trip_parties.released_at: 66.7 % NULL
- trip_parties: 4221 rows over 1407 distinct trip_id

## Columns over 30 % NULL

### trip_parties

- released_at (TIMESTAMP): 66.7 %
