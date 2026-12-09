# ride-sharing / dimensional

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| dim_date | 8 | 13 | 8 |
| dim_driver | 6 | 4 | 6 |
| dim_rider | 12 | 3 | 12 |
| dim_zone | 5 | 3 | 5 |
| fact_driver_assignment | 1407 | 6 | 6 |
| fact_driver_busy | 1140 | 5 | 6 |
| fact_match_wait | 840 | 5 | 840 |
| fact_trip | 1407 | 10 | 1407 |
| fact_trip_state | 6260 | 5 | 1407 |

## Signatures

- fact_driver_assignment: 1407 rows over 6 distinct driver_id
- fact_driver_busy: 1140 rows over 6 distinct driver_id
- fact_trip_state: 6260 rows over 1407 distinct trip_id

## Columns over 30 % NULL
