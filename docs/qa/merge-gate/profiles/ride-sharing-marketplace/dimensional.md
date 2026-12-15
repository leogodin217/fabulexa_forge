# ride-sharing-marketplace / dimensional

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| dim_date | 31 | 13 | 31 |
| dim_driver | 2073 | 13 | 2073 |
| dim_rider | 2421 | 17 | 2421 |
| dim_zone | 3 | 8 | 3 |
| fact_driver_journey | 23934 | 5 | 2073 |
| fact_driver_zone | 5777 | 6 | 2073 |
| fact_match | 6520 | 9 | 6520 |
| fact_rider_journey | 37123 | 5 | 2421 |
| fact_rider_loyalty | 4978 | 5 | 2421 |
| fact_zone_demand_pressure | 675 | 5 | 3 |
| fact_zone_driver_pull | 472 | 5 | 3 |
| fact_zone_rider_pull | 472 | 5 | 3 |
| fact_zone_supply_pressure | 1355 | 5 | 3 |

## Signatures

- fact_driver_journey: 23934 rows over 2073 distinct driver_id
- fact_driver_zone.exited_at: 35.9 % NULL
- fact_driver_zone: 5777 rows over 2073 distinct driver_id
- fact_rider_journey: 37123 rows over 2421 distinct rider_id
- fact_rider_loyalty.exited_at: 48.6 % NULL
- fact_rider_loyalty: 4978 rows over 2421 distinct rider_id
- fact_zone_demand_pressure: 675 rows over 3 distinct zone_id
- fact_zone_driver_pull: 472 rows over 3 distinct zone_id
- fact_zone_rider_pull: 472 rows over 3 distinct zone_id
- fact_zone_supply_pressure: 1355 rows over 3 distinct zone_id

## Columns over 30 % NULL

### fact_driver_zone

- exited_at (TIMESTAMP): 35.9 %

### fact_rider_loyalty

- exited_at (TIMESTAMP): 48.6 %
