# ride-sharing / corrupted-source

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| dispatch_queue_waits | 914 | 5 | 1 |
| dispatch_queues | 1 | 5 | 1 |
| driver_assignments | 1454 | 5 | 6 |
| drivers | 6 | 7 | 6 |
| riders | 12 | 3 | 12 |
| trip_parties | 2908 | 7 | 1454 |
| trips | 1454 | 7 | 1454 |
| versions | 8975 | 6 | 8975 |
| zones | 5 | 3 | 5 |

## Signatures

- dispatch_queue_waits: 914 rows over 1 distinct dispatch_queue_id
- driver_assignments: 1454 rows over 6 distinct driver_id
- trip_parties.released_at: 50.1 % NULL
- trip_parties: 2908 rows over 1454 distinct trip_id

## Columns over 30 % NULL

### trip_parties

- released_at (TIMESTAMP): 50.1 %
