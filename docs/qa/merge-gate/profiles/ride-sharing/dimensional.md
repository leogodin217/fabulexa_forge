# ride-sharing / dimensional

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| dim_date | 8 | 13 | 8 |
| dim_driver | 6 | 4 | 6 |
| dim_rider | 10000 | 3 | 10000 |
| dim_trip | 1531 | 2 | 1531 |
| dim_zone | 5 | 3 | 5 |
| fact_driver_assignment | 1531 | 6 | 6 |
| fact_driver_busy | 1009 | 5 | 6 |
| fact_match_wait | 1028 | 5 | 1028 |
| fact_trip | 1531 | 9 | 1531 |
| fact_trip_state | 6937 | 5 | 1531 |

## Signatures

- fact_driver_assignment: 1531 rows over 6 distinct driver_id
- fact_driver_busy: 1009 rows over 6 distinct driver_id
- fact_trip_state: 6937 rows over 1531 distinct trip_id

## Columns over 30 % NULL
