# ride-sharing / dimensional

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| dim_date | 8 | 13 | 8 |
| dim_driver | 6 | 4 | 6 |
| dim_rider | 12 | 3 | 12 |
| dim_zone | 5 | 3 | 5 |
| fact_driver_assignment | 1454 | 6 | 6 |
| fact_driver_busy | 1083 | 5 | 6 |
| fact_match_wait | 914 | 5 | 914 |
| fact_trip | 1454 | 11 | 1454 |
| fact_trip_state | 6520 | 5 | 1454 |

## Signatures

- fact_driver_assignment: 1454 rows over 6 distinct driver_id
- fact_driver_busy: 1083 rows over 6 distinct driver_id
- fact_trip_state: 6520 rows over 1454 distinct trip_id

## Columns over 30 % NULL
